"""A result for each (studies/by.py): by = ["Nf"] of a CSV value: a value of it for each value of the file's column Nf, a row
of the results for each, Nf one of its values: results.csv, summary.csv, Post-process, Plot; what fixed it in the condition
(Nf == 8) taken out, the plots of before fixed to it."""

import contextlib
import csv
import io
import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

from shipyard.studies import (by_rows, check_by_names, check_extract, check_plots, csv_facts, extract_from_form, extract_metrics, pins_dropped, plots_fixed,
                              plots_freed, plots_from_form, study_toml)
from shipyard.studies.by import BY_MOST, by_value, metrics_text, pinned, uses_column, where_parts
from shipyard.cli.text import print_runs
from tests.support import Sandbox
from tests.unit.test_attcopy import AttemptCase

TIME = {"name": "time", "how": "csv", "file": "stdout", "column": "time", "match": "first"}
FILE = """Kernel,Nc,Ns,Nf,time,sites
M,3,4,8,0.80,64
M,3,4,1,0.10,64
D,3,4,1,9.10,64
M,3,4,2,0.20,64
M,3,4,1,0.11,64
"""


def value(**kw):
  return check_extract([{**TIME, **kw}], "s", {})[0]


def taken(extract, text, point=None):
  """What extract_metrics takes of a run with this stdout: (metrics, problems)."""
  with tempfile.TemporaryDirectory() as d:
    (Path(d) / "stdout").write_text(text)
    s = SimpleNamespace(extract=check_extract(extract, "s", {}), derive_cols=[], warmup=0, output_paths={}, hook=lambda *a: None)
    return extract_metrics(s, Path(d), point or {}, None)


class ByKeyTest(unittest.TestCase):
  def test_checked(self):
    self.assertEqual(value(by=["Nf"])["by"], ["Nf"])
    self.assertEqual(value(by=["Nf", "Nc"])["by"], ["Nf", "Nc"])
    for bad in ("", [""], ["Nf", "Nf"], [3], 3, {"a": 1}, ["a\nb"]):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, r"time: by = \[the columns"):
        value(by=bad)
    with self.assertRaisesRegex(ValueError, "by = time: its own column"):
      value(by=["Nf", "time"])
    with self.assertRaisesRegex(ValueError, "by = the columns of a CSV column's file"):
      check_extract([{"name": "t", "regex": "t=(.*)", "by": ["Nf"]}], "s", {})

  def test_its_names_are_new_ones(self):
    """Nf is a value of the results: none the study has, nor another column of them."""
    e = [value(by=["Nf"])]
    check_by_names(e, [], {"n", "step"}, "s")
    for values, derive, more, why in (({"Nf"}, [], [], "a value of the study"), (set(), [{"name": "Nf", "expr": "1"}], [], "a derived column"),
                                      (set(), [], [value(name="Nf", column="x")], "a value taken")):
      with self.subTest(why=why), self.assertRaisesRegex(ValueError, f"a result for each Nf: Nf is {why}"):
        check_by_names([*e, *more], derive, values, "s")
    for n in ("nodes", "elapsed_s", "machine", "current"):
      with self.subTest(n=n), self.assertRaisesRegex(ValueError, f"{n} is a column of the results already"):
        check_by_names([value(by=[n])], [], set(), "s")

  def test_from_the_page_and_written(self):
    form = {"name": "time", "how": "csv", "file": "stdout", "column": "time", "by": [" Nf ", "Nc", "", "Nf"], "where": 'Kernel == "M"'}
    got = extract_from_form([form])
    self.assertEqual(got[0]["by"], ["Nf", "Nc"])
    self.assertNotIn("by", extract_from_form([{**form, "by": []}])[0])  # (none: no key, an older shipyard reads it)
    self.assertNotIn("by", extract_from_form([{**form, "how": "regex", "regex": "t=(.*)"}])[0])
    text = study_toml({"name": "s", "extract": got})
    self.assertIn('by = ["Nf", "Nc"]', text)
    self.assertEqual(tomllib.loads(text)["extract"], got)

  def test_columns_of_a_plot_series(self):
    """columns = a number, or a name of the plot series: a column per value of it."""
    p = {"name": "p", "x": "n", "y": ["t"], "panels": ["step", "Nf"]}
    self.assertEqual(check_plots([{**p, "columns": "Nf"}], "s")[0]["columns"], "Nf")
    for bad in ("Nc", "", "2", 0, True, ["Nf"]):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "columns = a whole number, 1 or more"):
        check_plots([{**p, "columns": bad}], "s")
    got = plots_from_form([{**p, "columns": "Nf"}, {**p, "name": "q", "columns": "3"}, {**p, "name": "r", "columns": ""}])
    self.assertEqual([x.get("columns") for x in got], ["Nf", 3, None])
    self.assertIn('columns = "Nf"', study_toml({"name": "s", "plot": got[:1]}))


class ByTakenTest(unittest.TestCase):
  def test_a_value_for_each(self):
    """The first (last, n-th, all) of the rows of each; in the order of the values, numbers as numbers."""
    where = 'Kernel == "M"'
    for match, want in (("first", [0.10, 0.20, 0.80]), ("last", [0.11, 0.20, 0.80]), ("all", [[0.10, 0.11], [0.20], [0.80]])):
      with self.subTest(match=match):
        got, problems = taken([{**TIME, "by": ["Nf"], "where": where, "match": match}], FILE)
        self.assertEqual((got, problems), ({"time": {"by": ["Nf"], "rows": [[[n], v] for n, v in zip([1, 2, 8], want)]}}, []))
    got, problems = taken([{**TIME, "by": ["Nf"], "where": where, "match": 1}], FILE)  # (Nf = 1 alone has a second one)
    self.assertEqual(got, {"time": {"by": ["Nf"], "rows": [[[1], 0.11]]}})
    self.assertEqual([p.split(": ")[1] for p in problems], ["Nf=2", "Nf=8"])
    two, _ = taken([{**TIME, "by": ["Kernel", "Nf"]}], FILE)
    self.assertEqual([k for k, _ in two["time"]["rows"]], [["D", 1], ["M", 1], ["M", 2], ["M", 8]])

  def test_in_its_unit(self):
    got, _ = taken([{**TIME, "by": ["Nf"], "where": "Nf > 1", "unit": "s", "show": "ms"}], FILE)
    self.assertEqual(got["time"]["rows"], [[[2], 200.0], [[8], 800.0]])

  def test_not_found(self):
    for by, text, why in ((["Nx"], FILE, "a result for each Nx: no column Nx \\(the header: Kernel, Nc"), (["Nf"], "1,2,3\n4,5,6\n", "no column|no header row")):
      with self.subTest(by=by):
        got, problems = taken([{**TIME, "by": by}], text)
        self.assertEqual(got, {})
        self.assertRegex(problems[0], why)
    many = "Nf,time\n" + "".join(f"{i},1\n" for i in range(BY_MOST + 1))
    got, problems = taken([{**TIME, "by": ["Nf"]}], many)
    self.assertEqual(got, {})
    self.assertIn(f"more than {BY_MOST}", problems[0])
    got, _ = taken([{**TIME, "by": ["Nf"]}], "Nf,time\n,3\n1,4\n")  # (a row without one: of none)
    self.assertEqual(got["time"]["rows"], [[[1], 4.0]])

  def test_values_as_numbers(self):
    self.assertEqual([by_value(x) for x in ("1", " 1.0", "1e0", "0.5", "M", "nan", "")], [1, 1, 1, 0.5, "M", "nan", ""])


class ByRowsTest(unittest.TestCase):
  T = {"by": ["Nf"], "rows": [[[1], 0.1], [[2], 0.2]]}

  def test_none(self):
    self.assertEqual(by_rows({"t": 1}), [({}, {"t": 1}, {})])

  def test_a_row_for_each_and_what_is_of_the_whole_attempt(self):
    got = by_rows({"t": self.T, "iters": 7}, [{"name": "r", "expr": "iters * 2"}, {"name": "x", "expr": "t * iters"}, {"name": "y", "expr": "Nf * 2"}, {"name": "z", "expr": "r + 1"}])
    self.assertEqual([(by, m) for by, m, _ in got], [({"Nf": 1}, {"t": 0.1, "iters": 7}), ({"Nf": 2}, {"t": 0.2, "iters": 7})])
    self.assertEqual([f for _, _, f in got], [{"iters": [], "r": [], "z": []}] * 2)  # (x and y: of each Nf)

  def test_one_of_fewer_of_them_is_in_each_row_it_holds_for(self):
    two = {"by": ["Nf", "Nc"], "rows": [[[1, 2], "a"], [[1, 3], "b"], [[2, 3], "c"]]}
    got = by_rows({"t": self.T, "u": two})
    self.assertEqual([(by, m) for by, m, _ in got], [({"Nf": 1, "Nc": 2}, {"t": 0.1, "u": "a"}), ({"Nf": 1, "Nc": 3}, {"t": 0.1, "u": "b"}), ({"Nf": 2, "Nc": 3}, {"t": 0.2, "u": "c"})])
    self.assertEqual({json.dumps(f) for _, _, f in got}, {'{"t": ["Nf"]}'})

  def test_values_of_columns_apart(self):
    got = by_rows({"t": self.T, "u": {"by": ["Nc"], "rows": [[[3], 5]]}})
    self.assertEqual([(by, m) for by, m, _ in got], [({"Nf": 1}, {"t": 0.1}), ({"Nf": 2}, {"t": 0.2}), ({"Nc": 3}, {"u": 5})])

  def test_one_missing(self):
    got = by_rows({"t": self.T, "u": {"by": ["Nf"], "rows": [[[2], 5]]}})
    self.assertEqual([m for _, m, _ in got], [{"t": 0.1}, {"t": 0.2, "u": 5}])

  def test_in_a_line(self):
    self.assertEqual(metrics_text({"t": self.T, "n": 3, "l": [1]}), "t=0.1 (Nf=1), 0.2 (Nf=2) n=3")


class ConditionTest(unittest.TestCase):
  def test_parts(self):
    for text, want in (('Kernel == "M" and Nf==8', ['Kernel == "M"', "Nf==8"]), ('(a == 1 and b == 2) and c == "x and y"', ["a == 1", "b == 2", 'c == "x and y"']),
                       ("a == 1 or b == 2", ["a == 1 or b == 2"]), ("(a == 1 or b == 2) and c == 3", ["(a == 1 or b == 2)", "c == 3"]),
                       ("(a == 1) and (b == 2)", ["(a == 1)", "(b == 2)"]), ("`a and b` == {x[0]}", ["`a and b` == {x[0]}"]), ("not a == 1 and b", ["not a == 1", "b"])):
      with self.subTest(text=text):
        self.assertEqual(where_parts(text), want)

  def test_what_fixes_a_column(self):
    for part, want in (("Nf == 8", ("Nf", 8)), ("8==Nf", ("Nf", 8)), ("(Nf == 8.0)", ("Nf", 8)), ('`my col` == "a"', ("my col", "a")), ("Nf >= 8", None), ("Nf == Nc", None),
                       ("Nf == {n}", None), ("Nf == 1 == 1", None), ("Nf ==", None), ("Nf % 2 == 0", None)):
      with self.subTest(part=part):
        self.assertEqual(pinned(part), want)

  def test_reads_a_column(self):
    for part, name, want in (("Nf == 8", "Nf", True), ("Nff == 8", "Nf", False), ('a == "Nf"', "Nf", False), ("`Nf` == 8", "Nf", True), ("a == {Nf}", "Nf", False), ("Nx*Nf > 2", "Nf", True)):
      with self.subTest(part=part):
        self.assertIs(uses_column(part, name), want)

  def test_what_a_file_offers(self):
    """The columns with their values in the rows the condition leaves; those it fixes: with their values without that part;
    no measured numbers; several rows of one result: the column they differ in."""
    e = value(where='Kernel == "M" and Nf==8')
    f = csv_facts(e, FILE, {})
    self.assertEqual(f["cols"], [["Kernel", ["M"], 1], ["Nc", [3], 1], ["Ns", [4], 1], ["Nf", [8], 1], ["sites", [64], 1]])
    self.assertEqual(f["free"]["Nf"], {"vals": [1, 2, 8], "n": 3, "cut": "Nf==8", "where": 'Kernel == "M"'})
    self.assertEqual(f["free"]["Kernel"]["cut"], 'Kernel == "M"')
    self.assertEqual((f["n"], f["differ"]), (0, []))
    f = csv_facts(value(by=["Nf"]), FILE, {}, skip={"sites", "Nc"})
    self.assertEqual((f["n"], f["differ"]), (3, [["Kernel", ["D", "M"]]]))
    self.assertEqual([c[0] for c in f["cols"]], ["Kernel", "Ns", "Nf"])
    self.assertIsNone(csv_facts(e, "", {}))
    self.assertIsNone(csv_facts(e, "1,2\n3,4\n", {}))  # (no header)
    self.assertIsNone(csv_facts(value(where="Nope == 1"), FILE, {}))  # (said by the value itself)

  def test_the_plots_of_before(self):
    old, new = [value(where='Kernel == "M" and Nf==8')], [value(where='Kernel == "M"', by=["Nf"])]
    pins = pins_dropped(old, new)
    self.assertEqual(pins, [("time", {"Nf": 8})])
    self.assertEqual(pins_dropped(old, [value(where="Nf==8", by=["Nf"])]), [])  # (it is still there)
    self.assertEqual(pins_dropped(old, [value()]), [])  # (no result for each: the condition alone changed)
    self.assertEqual(pins_dropped(new, new), [])
    derive = [{"name": "twice", "expr": "rate * 2"}, {"name": "rate", "expr": "1 / time"}, {"name": "far", "expr": "elapsed_s * 2"}]
    self.assertEqual(pins_dropped(old, new, derive), [("time", {"Nf": 8}), ("rate", {"Nf": 8}), ("twice", {"Nf": 8})])  # (worked out of it)
    plots = [{"name": "a", "x": "n", "y": ["time"], "fixed": {"m": 1}}, {"name": "b", "x": "Nf", "y": ["time"]}, {"name": "c", "x": "n", "y": ["other"]},
             {"name": "d", "x": "n", "y": ["time"], "series": ["m", "Nf"]}, {"name": "e", "x": "n", "y": "time"}, {"name": "f", "x": "n", "y": ["time"], "fixed": {"Nf": 2}}]
    self.assertEqual(plots_fixed(plots, pins), [{"plot": "a", "fixed": {"Nf": 8}}, {"plot": "e", "fixed": {"Nf": 8}}])
    self.assertEqual([p.get("fixed") for p in plots], [{"m": 1, "Nf": 8}, None, None, None, {"Nf": 8}, {"Nf": 2}])
    self.assertEqual(plots_fixed([{"name": "a", "x": "n", "y": ["time"]}], [("time", {"Nf": 8}), ("time", {"Nf": 4})]), [])  # (two values: neither)
    self.assertEqual(plots_freed(plots, {"Nf"}), [{"plot": n, "fixed": {"Nf": None}} for n in "aef"])
    self.assertEqual([p.get("fixed") for p in plots], [{"m": 1}, None, None, None, {}, {}])


class ByAttemptTest(AttemptCase):
  """A study of data points whose attempts have a CSV file with a row per Nf."""
  EX = {"name": "time", "how": "csv", "file": "data", "column": "time", "match": "first"}

  def with_files(self):
    s = self.run_all()
    for a in self.attempts():
      n = json.loads(a["point"])["n"] if "point" in a.keys() and a["point"] else int(a["slug"].rpartition("n=")[2])
      rows = "".join(f"M,{f},{f * n / 10 + a['rep'] / 1000}\nD,{f},{f * n}\n" for f in (1, 2, 8) if (n, f) != (2, 8))
      (self.y.attempt_local(s, a) / "out.txt").write_text("Kernel,Nf,time\n" + rows)
    return s

  def saved(self, **kw):
    return self.y.save_post(self.name, {"extract": [{**self.EX, **kw}], "combine": "mean"})

  def results(self):
    s = self.y.study(self.name)
    return list(csv.DictReader(io.StringIO(s.results.read_text())))

  def test_the_results(self):
    """A row per Nf, Nf a column beside the point's values; the repeats combined per point and Nf; no attempt outdated."""
    self.with_files()
    before = self.y.repeat_states(self.y.study(self.name))["counts"]
    self.saved(by=["Nf"], where='Kernel == "M"')
    self.assertEqual(self.y.repeat_states(self.y.study(self.name))["counts"], before)
    self.assertEqual({r["current"] for r in self.results()}, {"yes"})
    self.assertTrue(all(json.loads(a["metrics"])["time"]["by"] == ["Nf"] for a in self.attempts()))
    rows = [r for r in self.results() if r["warmup"] == "no"]
    self.assertEqual(sorted((r["n"], r["repeat"], r["Nf"], float(r["time"])) for r in rows),
                     sorted((str(n), str(k), str(f), f * n / 10 + k / 1000) for n in (1, 2) for k in (2, 3) for f in (1, 2, 8) if (n, f) != (2, 8)))
    head = list(rows[0])
    self.assertLess(head.index("n"), head.index("Nf"))
    self.assertLess(head.index("Nf"), head.index("repeat"))  # (among the values)
    s = self.y.study(self.name)
    summary = list(csv.DictReader(io.StringIO((s.results.parent / "summary.csv").read_text())))
    self.assertEqual(sorted((r["n"], r["Nf"]) for r in summary), [("1", "1"), ("1", "2"), ("1", "8"), ("2", "1"), ("2", "2")])
    got = self.y.selection_results(self.name)
    self.assertEqual((got["by"], len(got["rows"]), got["warm"]), (["Nf"], 15, 2))  # (warm: the attempts, not their rows)
    self.assertEqual(self.y.selection_results(self.name, "all")["csv"].count("\n"), 1 + 15)

  def test_post_process(self):
    s = self.with_files()
    post = {"extract": [{**self.EX, "where": 'Kernel == "M" and Nf==1'}], "derive": [{"name": "half", "expr": "time / 2"}], "combine": "mean"}
    p = self.y.process_preview(self.name, post)
    self.assertEqual((len(p["runs"]), p["by"], [x["free"]["Nf"]["vals"] for x in p["csv"]]), (4, [], [[1, 2, 8]]))
    post["extract"][0].update(where='Kernel == "M"', by=["Nf"])
    p = self.y.process_preview(self.name, post)
    self.assertEqual((p["total"], p["shown"], len(p["runs"]), p["by"], p["axes"]), (4, 4, 10, ["Nf"], ["step", "n", "Nf"]))
    one = [r for r in p["runs"] if r["id"] == p["runs"][0]["id"]]
    self.assertEqual([(r["by"], r["nth"], r["values"]["Nf"]) for r in one], [({"Nf": f}, i, f) for i, f in enumerate((1, 2, 8))])
    self.assertEqual([round(r["derived"]["half"], 6) for r in one], [round(r["metrics"]["time"] / 2, 6) for r in one])
    self.assertEqual(len(p["summary"]), 1 + 5)
    f = self.y.process_preview(self.name, post, file="data")["file"]
    used = [f["text"][x["s"]:x["e"]] for x in f["spans"] if x["used"]]
    self.assertEqual(used, [str(r["metrics"]["time"]) for r in p["runs"] if r["id"] == f["run"]])  # (one marked per Nf)
    every = self.y.process_preview(self.name, post, every=True)
    self.assertEqual((every["total"], every["shown"], len(every["runs"])), (6, 6, 15))
    for bad, why in ((["n"], "a result for each n: n is a value of the study"), (["Nope"], None)):
      post["extract"][0]["by"] = bad
      if why:
        with self.assertRaisesRegex(ValueError, why):
          self.y.process_preview(self.name, post)
      else:
        self.assertRegex(self.y.process_preview(self.name, post)["runs"][0]["problems"][0], "no column Nope")
    self.assertTrue(s)

  def test_saved_its_plots_stay_as_they_were(self):
    self.with_files()
    self.saved(where='Kernel == "M" and Nf==8')
    self.y.save_plots(self.name, [{"name": "t", "x": "n", "y": ["time"]}, {"name": "u", "x": "n", "y": ["elapsed_s"]}])
    f = self.y.study_entry(self.name)[0]
    before = tomllib.loads(f.read_text())
    self.assertNotIn("fixed", before["plot"][0])
    got = self.saved(where='Kernel == "M"', by=["Nf"])
    self.assertEqual(got["plots_fixed"], [{"plot": "t", "fixed": {"Nf": 8}}])
    after = tomllib.loads(f.read_text())
    self.assertEqual([p.get("fixed") for p in after["plot"]], [{"Nf": 8}, None])
    self.assertEqual({k: v for k, v in after.items() if k not in ("extract", "plot")}, {k: v for k, v in before.items() if k not in ("extract", "plot")})
    self.assertEqual((after["extract"][0]["by"], after["extract"][0]["where"]), (["Nf"], 'Kernel == "M"'))
    self.assertNotIn("plots_fixed", self.saved(where='Kernel == "M"', by=["Nf"]))
    got = self.saved(where='Kernel == "M" and Nf==8')
    self.assertEqual(got["plots_fixed"], [{"plot": "t", "fixed": {"Nf": None}}])
    after = tomllib.loads(f.read_text())
    self.assertFalse(after["plot"][0].get("fixed"))
    self.assertEqual({r["time"] for r in self.results() if r["n"] == "2"}, {""})  # (no Nf = 8 there)

  def test_a_name_of_the_study(self):
    self.with_files()
    with self.assertRaisesRegex(ValueError, "a result for each n: n is a value of the study"):
      self.saved(by=["n"])


class ByRunsTest(unittest.TestCase):
  """An older study, of runs: a row per Nf of a run in its plan, its results and on the command line."""

  def test_a_run(self):
    sb = Sandbox()
    self.addCleanup(sb.close)
    sb.add_study("mr", """name = "mr"
code = "demo"
targets = ["local%default"]
script = "job.sh"
[axes]
n = [1, 2]
[[extract]]
name = "time"
how = "csv"
column = "time"
by = ["Nf"]
[[derive]]
name = "half"
expr = "time / 2 + Nf"
""")
    y = sb.yard()
    try:
      s = y.study("mr")
      for r in y.runs_of(s)[0]:
        n = r["point"]["values"]["n"]
        d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "mr", r["point"]["slug"]),)))
        d.mkdir(parents=True)
        (d / "stdout").write_text(f"Nf,time\n2,{n}\n1,{2 * n}\n")
      y.write_results(s, again=True)
      rows = list(csv.DictReader(io.StringIO(s.results.read_text())))
      self.assertEqual([(r["n"], r["Nf"], float(r["time"]), float(r["half"])) for r in rows], [("1", "1", 2, 2), ("1", "2", 1, 2.5), ("2", "1", 4, 3), ("2", "2", 2, 3)])
      plan = y.study_plan("mr")
      self.assertEqual(plan["by"], ["Nf"])
      run = next(r["run"] for r in plan["runs"] if r["values"]["n"] == 1)
      self.assertEqual(run["rows"], [{"by": {"Nf": 1}, "metrics": {"time": 2.0, "half": 2.0}}, {"by": {"Nf": 2}, "metrics": {"time": 1.0, "half": 2.5}}])
      self.assertNotIn("time", run["metrics"])
      p = y.process_preview("mr", {"extract": [{"name": "time", "how": "csv", "column": "time", "by": ["Nf"]}]})
      self.assertEqual([(r["by"]["Nf"], r["nth"], r["metrics"]["time"]) for r in p["runs"]][:2], [(1, 0, 2.0), (2, 1, 1.0)])
      out = io.StringIO()
      with contextlib.redirect_stdout(out):
        print_runs(plan["runs"], None)
      self.assertIn("Nf=1: time=2.0 half=2.0; Nf=2: time=1.0 half=2.5", out.getvalue())
    finally:
      y.db.close()


if __name__ == "__main__":
  unittest.main()
