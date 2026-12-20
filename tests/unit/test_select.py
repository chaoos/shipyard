"""The results of a selection of runs (studies/selection.py: its text; runs/select.py): which runs each takes, their rows
and files, saved ones; a plot's data, Post-process of one, names of a study's versions; the command line."""

import csv
import io
import json
import os
import time
import unittest
from unittest import mock

from tests.unit.test_states import ONE_RUN, Case, T

from shipyard.hub import NotFound
from shipyard.impact import data_naming, study_why
from shipyard.studies import RUN_COLUMNS, clean_selection, is_spec, parse_selection, selection_text
from shipyard.studies.plots import check_plots

MORE = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\necho more\n{launcher} {prefix}/bin/demo --n {n}\n"
VALUES = '[[extract]]\nname = "t"\nregex = "t (\\\\d+)"'
DAY = 1765800000


class TextTest(unittest.TestCase):
  def test_read_and_written(self):
    for text, sel, out in (
        (None, {"use": "current"}, "current"),
        ("  ", {"use": "current"}, "current"),
        ("Latest", {"use": "latest"}, "latest"),
        ("batches: #14, 12,12", {"use": "batches", "batches": [12, 14]}, "batches:12,14"),
        ("Collects:#108,105 where step=a", {"use": "collects", "collects": [105, 108], "where": {"step": ["a"]}}, "collects:105,108 where step=a"),
        ("versions:7,v5-3", {"use": "versions", "versions": [[3, 5], [7, 7]]}, "versions:3-5,7"),
        ("all where state=completed machine=beverin|daint", {"use": "all", "where": {"state": ["completed"], "machine": ["beverin", "daint"]}},
         "all where state=completed machine=beverin|daint"),
        ('current where current="files missing"|yes batch=', {"use": "current", "where": {"current": ["files missing", "yes"], "batch": [""]}},
         'current where current="files missing"|yes batch=""'),
        (r'all where q="a \"b\" | c\\d" n=1 n=2', {"use": "all", "where": {"q": ['a "b" | c\\d'], "n": ["1", "2"]}},
         r'all where q="a \"b\" | c\\d" n=1|2')):
      with self.subTest(text):
        self.assertEqual(parse_selection(text), sel)
        self.assertEqual(selection_text(sel), out)
        self.assertEqual(parse_selection(out), sel)
        self.assertEqual(clean_selection(json.loads(json.dumps(sel))), sel)

  def test_refused(self):
    for text, why in (("batches:", "which batches"), ("batches:12,x", "x is no number"), ("collects:", "which collects"), ("collects:x", "x is no number of a Collect"), ("versions:3-", "3- is no version"), ("all where", "where what"),
                      ("all where state", "state is no NAME=VALUE"), ('all where state="a', "is no NAME=VALUE"), ("old ones", "not a selection")):
      with self.subTest(text), self.assertRaisesRegex(ValueError, why):
        parse_selection(text)
    for sel in ({}, {"use": "none"}, {"use": "all", "batches": [1]}, {"use": "batches", "batches": []}, {"use": "batches", "batches": ["1"]}, {"use": "collects", "batches": [1]}, {"use": "collects", "collects": []},
                {"use": "versions", "versions": [3]}, {"use": "all", "where": {"n": "1"}}, {"use": "all", "where": {"a b": ["1"]}}):
      with self.subTest(sel), self.assertRaises(ValueError):
        clean_selection(sel)

  def test_a_name_is_none(self):
    self.assertEqual([is_spec(x) for x in ("all", "all where n=1", "batches:1", "collects: 3", "all of them", "latest run", "versions", "v3")],
                     [True, True, True, True, False, False, False, False])


class SelectTest(Case):
  def rows(self, data=None):
    """Its rows: the run of each."""
    return [r["run"] for r in self.y.selection_results(self.name, data)["rows"]]

  def table(self, data=None):
    return list(csv.DictReader(io.StringIO(self.y.selection_results(self.name, data)["csv"])))

  def ended(self, slug, t, queued, **cols):
    """A run that printed t."""
    i = self.run_(slug, queued=queued, **cols)
    self.local(i, stdout=f"t {t}\n")
    return i

  def mixed(self, **kw):
    """n=1: outdated, current, failed later; n=2: one of a Try that does not count; n=1 waits. 1 repeat."""
    self.study(tail=VALUES, **kw)
    run, off = self.batch(), self.batch("try", 0)
    old = self.ended("n=1", 1, DAY, batch=run)
    self.study(tail=VALUES, script=MORE)
    cur, aside = self.ended("n=1", 2, DAY + 86400, batch=run), self.ended("n=2", 3, DAY + 1, batch=off)
    bad, wait = self.ended("n=1", 4, DAY + 2 * 86400, state="failed"), self.run_(state="waiting", queued=DAY + 9 * 86400)
    return old, cur, aside, bad, wait, run, off

  def test_which_runs(self):
    old, cur, aside, bad, wait, run, off = self.mixed()
    for data, want in ((None, [cur, bad]), ("current", [cur, bad]), ("latest", [cur, aside]), ("all", [old, cur, bad, aside]), (f"batches:{run}", [old, cur]),
                       (f"batches:{run},{off}", [old, cur, aside]), ({"use": "batches", "batches": [off]}, [aside])):
      with self.subTest(data):
        self.assertEqual(self.rows(data), want)
    self.assertEqual(self.y.selection_results(self.name, f"batches:{run},999")["said"], ["no Try or Run #999 (deleted?)"])

  def test_where(self):
    """Any of a name's values, all of the names; a column, or a value of the study; numbers as numbers."""
    old, cur, aside, bad, wait, run, off = self.mixed()
    self.sb.set_title("machines", "local", "Local box")
    self.addCleanup(lambda: self.sb.write("machines/local.toml", (self.sb.cfg_dir / "machines/local.toml").read_text().replace('title = "Local box"\n', "")))
    day = time.strftime("%Y-%m-%d", time.localtime(DAY))
    for where, want in (("state=completed", [old, cur, aside]), ("n=2", [aside]), ("n=1.0 state=failed", [bad]), ("n=1|2", [old, cur, bad, aside]), ("n=3", []),
                        ("current=outdated", [old]), (f"batch=#{run}", [old, cur]), ("batch=", [bad]), ("submitted_as=try", [aside]), (f"at={day}", [old, aside]),
                        ('machine="Local box"', [old, cur, bad, aside]), ("machine=local", [old, cur, bad, aside]), ("target=local", []), (f"target={T}", [old, cur, bad, aside]),
                        ("machine=other", []), (f"run={old}|{bad}", [old, bad]), ("repeat=1 state=completed n=1", [old, cur]), ("warmup=yes", [])):
      with self.subTest(where):
        self.assertEqual(self.rows(f"all where {where}"), want)
    self.assertEqual(self.rows("latest where current=outdated"), [old])  # (where first, then the newest)
    self.assertEqual(self.rows("current where state=completed"), [cur])
    with self.assertRaisesRegex(ValueError, "where zz: no column"):
      self.rows("all where zz=1")

  def test_where_of_a_grid(self):
    """Each of its parts as a number: the page writes 1.0 as 1."""
    self.study(axes="g = [[0.5, 1.0], [2, 4]]", script="#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --g {g}\n")
    a, b = self.run_("g=0.5x1.0", queued=1), self.run_("g=2x4", queued=2)
    for where, want in (("g=0.5x1", [a]), ("g=0.5x1.0", [a]), ("g=2x4|0.50x1", [a, b]), ("g=2", []), ("g=2x4x1", []), ("g=2x", [])):
      with self.subTest(where):
        self.assertEqual(self.rows(f"all where {where}"), want)

  def test_versions(self):
    """Those that ran with these versions of the study; its number and its name in their rows and where they are shown."""
    self.study(tail=VALUES)
    v = self.y.history_current_id("studies", self.name)
    a = self.ended("n=1", 1, 1, settings=v)
    self.study(tail=VALUES, axes="n = [1, 2, 3]")
    w = self.y.history_current_id("studies", self.name)
    b, c = self.ended("n=3", 2, 2, settings=w), self.ended("n=2", 3, 3)
    n, m = (self.y.history_ref(x)["n"] for x in (v, w))
    self.assertLess(n, m)
    self.assertEqual([self.rows(f"versions:{x}") for x in (n, m, f"{n}-{m}", m + 5)], [[a], [b], [a, b], []])
    self.assertEqual(self.y.selection_results(self.name, f"versions:{m + 5}")["said"], [f"no version {m + 5}"])
    self.assertEqual([r["version"] for r in self.table("all")], [str(n), "", str(m)])
    self.assertEqual(self.rows(f"all where version=v{n}"), [a])
    self.assertEqual(self.rows("all"), [a, c, b])
    # named
    self.assertEqual(self.y.name_version(self.name, n, "  before   three "), {"n": n, "name": "before three"})
    self.assertEqual(self.y.history_ref(v)["name"], "before three")
    self.assertNotIn("name", self.y.history_ref(w))
    self.assertEqual({x["n"]: x["name"] for x in self.y.history("studies", self.name)["versions"]}, {n: "before three", m: None})
    self.assertEqual(self.y.study_plan(self.name)["versions"]["names"], {str(n): "before three"})
    self.assertEqual(self.y.name_version(self.name, n, "")["name"], None)
    self.assertEqual(self.y.version_names(self.name), {})
    with self.assertRaisesRegex(ValueError, "80"):
      self.y.name_version(self.name, n, "x" * 81)
    with self.assertRaises(NotFound):
      self.y.name_version(self.name, 99, "x")

  def test_the_columns(self):
    """Which run a row is, after its values; the folder's results.csv and current are the same."""
    old, cur, aside, bad, wait, run, off = self.mixed()
    self.y.write_results(self.y.study(self.name), again=True)
    self.assertEqual((self.y.study(self.name).results).read_text(), self.y.selection_results(self.name)["csv"])
    rows = self.table("all")
    self.assertEqual(tuple(rows[0])[-len(RUN_COLUMNS):], RUN_COLUMNS)
    self.assertEqual([(r["run"], r["batch"], r["submitted_as"], r["current"], r["t"]) for r in rows],
                     [(str(old), str(run), "run", "outdated", "1.0"), (str(cur), str(run), "run", "yes", "2.0"),
                      (str(bad), "", "", "yes", "4.0"), (str(aside), str(off), "try", "yes", "3.0")])
    self.assertEqual(rows[0]["at"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(DAY)))

  def test_a_value_of_a_column_s_name(self):
    """The study's own version: that one, in the table and in where."""
    self.study(axes="version = [10, 20]", script="#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --n {version}\n")
    v = self.y.history_current_id("studies", self.name)
    a, b = self.run_("version=10", settings=v), self.run_("version=20", queued=2, settings=v)
    head = self.y.selection_results(self.name, "all")["csv"].splitlines()[0].split(",")
    self.assertEqual((head.count("version"), head.index("version")), (1, 1))
    self.assertEqual([r["version"] for r in self.table("all")], ["10", "20"])
    self.assertEqual(self.rows("all where version=20"), [b])

  def test_points_of_one_run(self):
    """Each by itself: its row, whether it counts."""
    self.study('one_run = ["n"]', script=ONE_RUN, tail=VALUES)
    slug = self.y.runs_of(self.y.study(self.name))[0][0]["point"]["slug"]
    a = self.run_(slug)
    self.y.dont_count(self.name, [[a, "n=1"]])
    self.assertEqual([r["n"] for r in self.table()], ["2"])
    self.assertEqual([r["n"] for r in self.table("all")], ["1", "2"])
    self.assertEqual([r["n"] for r in self.table("latest where n=1")], ["1"])
    for data, want in (("all", [a]), ("all where n=1|2", [a]), ("all where n=1", []), ("current", [])):  # (Delete…: the data chosen: not a run that has other points too)
      self.assertEqual(self.y.runs_kept(self.name, data=data)["chosen"], want, data)

  def test_values_of_now_nothing_written(self):
    """An outdated run has the values the study takes now; the runs' rows, the folder stay."""
    self.study()
    a = self.run_()
    self.local(a, stdout="t 5\n")
    self.study(tail=VALUES, script=MORE)
    s = self.y.study(self.name)
    was = [tuple(r) for r in self.y.q("SELECT * FROM runs WHERE study=?", (self.name,))]
    self.assertEqual(self.table("all")[0]["t"], "5.0")
    self.assertEqual([tuple(r) for r in self.y.q("SELECT * FROM runs WHERE study=?", (self.name,))], was)
    self.assertFalse(s.results.exists())
    self.assertEqual(self.rows(), [])

  def test_its_files_and_summary(self):
    """A file kept whole: its place in the results folder, where it is here; the repeats combined."""
    self.study("repeats = 2", tail=VALUES + '\n[[extract]]\nname = "f"\nhow = "file"\nfile = "out.txt"')
    a, b = self.ended("n=1", 1, 1), self.ended("n=1", 3, 2)
    self.local(a, **{"out.txt": "A"})
    r = self.y.selection_results(self.name, "all")
    self.assertEqual({k.partition("/n=1/")[2]: f.read_text() for k, f in r["files"].items()}, {f"{a}/out.txt": "A", f"{a}/stdout": "t 1\n", f"{b}/stdout": "t 3\n"})
    self.assertIn(r["rows"][0]["metrics"]["f"], r["files"])
    self.assertNotIn("f", r["rows"][1]["metrics"])
    self.assertIsNone(r["summary"])  # (not combined)
    toml = self.sb.studies / self.name / "study.toml"
    toml.write_text(toml.read_text().replace("repeats = 2\n", 'repeats = 2\ncombine = "mean"\n'))
    [row] = csv.DictReader(io.StringIO(self.y.selection_results(self.name, "all")["summary"]))
    self.assertEqual((row["n"], float(row["t"])), ("1", 2))

  def test_the_whole_size_by_both_names(self):
    """{global_size} of a scaling is {size} too: the tables have the columns of before (size, local_size; scripts read them),
    a run of before is in the same row of the summary as one of now; where and a value's file by either name."""
    self.study('repeats = 2\ncombine = "mean"', axes="", tail='[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [2]\nsize = [12]\n\n'
               + VALUES + '\nfile = "t_{global_size}.txt"', script="#!/bin/bash\n#SBATCH --nodes={nodes}\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --size {size}\n")
    old = self.run_("nodes=2_size=12", point=json.dumps({"nodes": 2, "nodes_grid": "2", "size": 12, "local_size": 6}))
    new = self.run_("nodes=2_size=12", queued=2)
    self.assertNotIn("global_size", json.loads(self.y.one("SELECT point FROM runs WHERE id=?", (new,))["point"]))
    self.local(old, **{"t_12.txt": "t 1\n"})
    self.local(new, **{"t_12.txt": "t 3\n"})
    r = self.y.selection_results(self.name, "all")
    head = r["csv"].splitlines()[0].split(",")
    self.assertEqual([k for k in head if "size" in k], ["size", "local_size"])
    self.assertEqual([x["metrics"]["t"] for x in r["rows"]], [1.0, 3.0])
    [row] = csv.DictReader(io.StringIO(r["summary"]))
    self.assertEqual((row["size"], row["repeats"], float(row["t"])), ("12", "2", 2))
    self.assertNotIn("global_size", row)
    self.assertEqual(self.rows("all where global_size=12"), [old, new])
    self.assertEqual(self.rows("all where size=12"), [old, new])

  def test_kept_while_nothing_changes(self):
    self.study(tail=VALUES)
    a = self.ended("n=1", 1, 1)
    with mock.patch.object(type(self.y), "results_of", autospec=True, side_effect=type(self.y).results_of) as of:
      for _ in range(3):
        self.assertEqual(self.rows("all"), [a])
      self.assertEqual(of.call_count, 1)
      b = self.ended("n=2", 2, 2)
      self.assertEqual(self.rows("all"), [a, b])
      self.y.dont_count(self.name, [[a, None]])
      self.assertEqual(self.rows("current"), [b])
      n = of.call_count
      self.study(tail=VALUES.replace('"t"', '"u"'))
      self.assertEqual(self.table("all")[0]["u"], "1.0")
      self.assertEqual(of.call_count, n + 1)

  def test_saved(self):
    old, cur, aside, bad, wait, run, off = self.mixed()
    save = lambda *a: self.y.save_selection(self.name, *a)  # noqa: E731
    self.assertEqual(save(" last  week ", f"batches:#{run}"), [{"name": "last week", "data": f"batches:{run}"}])
    self.assertEqual(save("good", {"use": "all", "where": {"state": ["completed"]}})[0], {"name": "good", "data": "all where state=completed"})
    self.assertEqual(self.rows("last week"), [old, cur])
    self.assertEqual((r := self.y.selection_results(self.name, "good"))["name"], "good")
    self.assertEqual(r["data"], "all where state=completed")
    self.assertEqual([x["data"] for x in save("last week", "all")], ["all where state=completed", "all"])  # (instead)
    self.assertEqual([x["name"] for x in self.y.study_plan(self.name)["selections"]], ["good", "last week"])
    self.assertEqual(save("copy", "good")[0]["data"], "all where state=completed")  # (as the one named is)
    for name, data, why in (("", "all", "a name"), ("x" * 81, "all", "80"), ("latest", "all", "a selection itself"), ("x", "all where zz=1", "zz"), ("x", "batches:", "which")):
      with self.subTest(name=name, data=data), self.assertRaisesRegex(ValueError, why):
        save(name, data)
    with self.assertRaisesRegex(NotFound, "no selection saved as 'nope'"):
      self.rows("nope")
    self.assertEqual([x["name"] for x in self.y.delete_selection(self.name, "good")], ["copy", "last week"])
    with self.assertRaises(NotFound):
      self.y.delete_selection(self.name, "good")
    self.y.x("DELETE FROM runs WHERE id=?", (wait,))
    self.y.delete_study(self.name)
    self.assertEqual(self.y.q("SELECT * FROM selections WHERE study=?", (self.name,)), [])

  def test_saved_follow_a_value_renamed(self):
    """In the form; another study's do not."""
    self.study(name="other_one")
    self.y.save_selection(self.name, "a", "all where n=1")
    self.study()
    self.y.save_selection(self.name, "a", "all where n=1 state=completed")
    form = self.y.study_form(self.name)["form"]
    form["axes"] = [{**form["axes"][0], "name": "size"}]
    self.y.save_study(self.name, form, renamed={"n": "size"})
    self.assertEqual([self.y.selections(self.y.study(x))[0]["data"] for x in (self.name, "other_one")], ["all where size=1 state=completed", "all where n=1"])

  def test_a_plot_s_data(self):
    """A selection, or a saved one's name (one not there: the current runs, said); one that does not read is refused."""
    plot = {"name": "p", "x": "n", "y": ["t"]}
    for data in ("latest", "batches:1,2", "last week"):
      self.assertEqual(check_plots([{**plot, "data": data}], "s")[0]["data"], data)
    with self.assertRaisesRegex(ValueError, "data = batches:x"):
      check_plots([{**plot, "data": "batches:x"}], "s")
    old, cur, aside, bad, wait, run, off = self.mixed()
    self.y.save_selection(self.name, "try", f"batches:{off}")
    out = self.y.process_preview(self.name, {"extract": []}, every=True, outdated=True, sets=["all", "try", "nope", "all where zz=1"])
    self.assertEqual(out["sets"]["all"]["runs"], {str(old): ["n=1"], str(cur): ["n=1"], str(bad): ["n=1"], str(aside): ["n=2"]})
    self.assertEqual({k: v for k, v in out["sets"]["try"].items()}, {"data": f"batches:{off}", "name": "try", "said": [], "runs": {str(aside): ["n=2"]}})
    self.assertEqual([(out["sets"][k]["data"], list(out["sets"][k]["runs"])) for k in ("nope", "all where zz=1")], [("current", [str(cur), str(bad)])] * 2)
    self.assertIn("no selection saved as 'nope': the current runs instead", out["sets"]["nope"]["said"][0])
    self.assertIn("zz", out["sets"]["all where zz=1"]["said"][0])

  def test_post_process_of_a_selection(self):
    old, cur, aside, bad, wait, run, off = self.mixed()
    post = {"extract": [{"name": "t", "regex": r"t (\d+)"}]}
    ran = lambda **kw: self.y.process_preview(self.name, post, **kw)  # noqa: E731
    was = ran()
    self.assertEqual(([r["id"] for r in was["runs"]], was["data"], was["sets"]), ([cur, bad], None, {}))
    self.assertEqual([r["id"] for r in ran(data="current")["runs"]], [cur, bad])
    out = ran(data="all")
    self.assertEqual([(r["id"], r["metrics"]["t"], r["batch"], r["submitted_as"], r["current"], r["in"]) for r in out["runs"]],
                     [(old, 1, run, "run", "outdated", True), (cur, 2, run, "run", "yes", True), (bad, 4, None, None, "yes", True), (aside, 3, off, "try", "yes", True)])
    self.assertEqual(out["data"], {"data": "all", "name": None, "said": []})
    self.y.dont_count(self.name, [[cur, None]])  # (current: there still, to tick again; not in the results)
    self.assertEqual([(r["id"], r["in"]) for r in ran(data="current")["runs"]], [(cur, False), (bad, True)])
    self.assertEqual([r["id"] for r in ran(data="latest")["runs"]], [cur, aside])

  def test_a_run_s_files_listed_once(self):
    """Post-process and Plot: not again for each of its points and values (a study of 1945 points took too long)."""
    self.study('one_run = ["n"]', script=ONE_RUN)
    self.local(self.run_(self.y.runs_of(self.y.study(self.name))[0][0]["point"]["slug"]), **{"a.txt": "t 1\n", "b.txt": "u 2\n"})
    post = {"extract": [{"name": k, "file": f, "regex": rf"{k} (\d+)"} for k, f in (("t", "a.txt"), ("u", "b.txt"))]}
    with mock.patch("shipyard.runs.post.run_limited", lambda fn, timeout: fn()), mock.patch("shipyard.studies.extract.os.walk", wraps=os.walk) as walk:
      out = self.y.process_preview(self.name, post, every=True, data="all")
    self.assertEqual(([r["metrics"] for r in out["runs"]], walk.call_count), ([{"t": 1, "u": 2}] * 2, 1))

  def test_a_plot_naming_a_machine_renamed(self):
    """Its data is not written again: the note says which plot."""
    d = {"targets": [], "plot": [{"name": "a", "data": "all where target=local%default|x"}, {"name": "b", "data": 'all where target="local%default2"'}, {"name": "c"}]}
    self.assertEqual(data_naming(d, {T: "local%gnu"}), ["a"])
    self.assertEqual(study_why(d, d, {T: "local%gnu"}), "plot a: check its data")


class OtherTest(Case):
  """In a sandbox of their own: a machine renamed, the command line."""

  def cli(self, *args):
    r = self.sb.cli("study", *args)
    return r.stdout, r.stderr

  def test_saved_follow_a_machine_renamed(self):
    self.study()
    self.y.save_selection(self.name, "a", f"all where machine=local|locals target={T}|local%other n=1")
    spec = lambda: self.y.one("SELECT spec FROM selections WHERE study=?", (self.name,))["spec"]  # noqa: E731
    self.y.rename_machine("local", "here")
    self.assertEqual(spec(), "all where machine=here|locals target=here%default|here%other n=1")
    self.y.rename_machine("here%other", "here%gnu")
    self.assertEqual(spec(), "all where machine=here|locals target=here%default|here%gnu n=1")

  def test_results_and_select(self):
    """--data prints the table only; select lists the saved ones with how many runs each takes."""
    self.study(tail=VALUES)
    b = self.batch("try", 0)
    a, c = self.run_(batch=b), self.run_(queued=2)
    for i in (a, c):
      self.local(i, stdout=f"t {i}\n")
    out, err = self.cli("results", self.name, "--data", f"batches:{b},99")
    self.assertEqual([(r["run"], float(r["t"])) for r in csv.DictReader(io.StringIO(out))], [(str(a), a)])
    self.assertIn("no Try or Run #99", err)
    self.assertFalse(self.y.study(self.name).results.exists())
    self.assertIn("no selections saved", self.cli("select", self.name)[0])
    self.assertEqual(self.cli("select", self.name, "--save", "tries", f"batches:{b}")[0], f"tries: batches:{b}  (1 run)\n")
    self.assertEqual(self.cli("results", self.name, "--data", "tries")[0].count("\n"), 2)
    self.assertEqual(self.cli("select", self.name, "--save", "every", "all")[0], f"every: all  (2 runs)\ntries: batches:{b}  (1 run)\n")
    self.assertEqual(self.cli("select", self.name, "--delete", "tries")[0], "every: all  (2 runs)\n")


if __name__ == "__main__":
  unittest.main()
