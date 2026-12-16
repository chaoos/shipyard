"""The value existing runs had of a name the study varies since (runs/assume.py): given as the study is saved, to runs
chosen later, taken back; never guessed, their own values as they ran, no trace in study.toml."""

import csv
import json
import unittest
from pathlib import Path

from tests.unit.test_states import Case, ONE_RUN
from tests.unit.test_submitting import JOB, SubmitCase

from shipyard.common import FieldError
from shipyard.runs.states import own_value


class AssumeTest(Case):
  def two(self, **kw):
    """The study of before: n = 1, 2, a run of each."""
    self.study(**kw)
    return self.run_(queued=1), self.run_("n=2", queued=2)

  def save(self, had=None, renamed=None, **axes):
    """The study saved by the form with the values NAME="1, 2" (None: without it)."""
    form = self.y.study_form(self.name)["form"]
    left = [a for a in form["axes"] if a["name"] not in axes]
    form["axes"] = left + [{"name": n, "values": v} for n, v in axes.items() if v is not None]
    return self.y.save_study(self.name, form, had=had, renamed=renamed)

  def had(self, *ids):
    return [json.loads(self.y.one("SELECT assumed FROM runs WHERE id=?", (i,))["assumed"] or "null") for i in ids]

  def now(self, *ids):
    """What each run is now: the point it is a run of, or None, and current."""
    st = self.states()
    return [(st[i]["run"]["point"]["slug"] if st[i]["run"] else None, st[i]["current"]) for i in ids]

  def rows(self):
    return [dict(r) for r in self.y.q("SELECT id, pkey, slug, point, points, run_env, variant, state FROM runs WHERE study=? ORDER BY id", (self.name,))]

  def test_given_with_the_save(self):
    """They are runs of the points with it (current: nothing else changed), only the others to run; their own values as
    they ran, nothing of it in study.toml; saved again without an answer: kept."""
    a, b = self.two()
    was = self.rows()
    self.assertEqual(self.save({"q": "1"}, q="1, 2")["assumed"], 2)
    self.assertEqual(self.had(a, b), [{"q": 1}, {"q": 1}])
    self.assertEqual(self.now(a, b), [("n=1_q=1", "yes"), ("n=2_q=1", "yes")])
    self.assertEqual([x[0] for x in self.new()], ["n=1_q=2", "n=2_q=2"])
    self.assertEqual(self.rows(), was)
    text = (self.sb.studies / self.name / "study.toml").read_text()
    self.assertNotIn("had", text)
    self.assertNotIn("assumed", text)
    self.assertEqual(self.save()["assumed"], 0)
    self.assertEqual(self.had(a, b), [{"q": 1}, {"q": 1}])

  def test_results_by_the_point(self):
    """results.csv: the point's values, the run's own name."""
    a = self.two()[0]
    self.local(a, stdout="t 5\n")
    self.save({"q": "1"}, q="1, 2")
    with open(self.y.study(self.name).results, newline="") as f:
      rows = list(csv.DictReader(f))
    self.assertEqual([(r["n"], r["q"]) for r in rows], [("1", "1"), ("2", "1")])

  def test_never_guessed(self):
    """No answer, or a save by TOML: not in the study, and it says so; what the form asks about."""
    a, b = self.two()
    self.assertEqual(self.y.study_form(self.name)["runs_had"], {"runs": [{"names": ["n"], "more": None, "n": 2}], "given": {}})
    self.assertEqual(self.save({"q": " "}, q="1, 2")["assumed"], 0)
    self.assertEqual((self.had(a, b), self.now(a, b)), ([None, None], [(None, "not in the study")] * 2))
    st = self.states()[a]
    self.assertEqual((st["gone"], st["lacks"]), ("the study now varies q too", {"q": None}))
    raw = self.y.study_form(self.name)["raw"]
    self.y.save_study_raw(self.name, raw.replace("[axes]", "[axes]\nk = [5]"))
    self.assertEqual((self.had(a), self.states()[a]["lacks"]), ([None], {"k": None, "q": None}))

  def test_chosen_runs(self):
    """Some had one, others another; those given none yet only, when none are named; taken back: not in the study."""
    a, b = self.two()
    c = self.run_(queued=3, batch=self.batch("try"))
    self.save(q="1, 2")
    r = self.y.assume(self.name, {"q": "2"}, [a])
    self.assertEqual(r, {"runs": 1, "ids": [a], "now": {"yes": 1}, "gone": {}})
    self.assertEqual(self.now(a, b, c), [("n=1_q=2", "yes"), (None, "not in the study"), (None, "not in the study")])
    batch = self.y.one("SELECT batch FROM runs WHERE id=?", (c,))["batch"]
    self.assertEqual(self.y.assume(self.name, {"q": 2}, batch=batch)["ids"], [c])
    self.assertEqual(self.y.assume(self.name, {"q": 1})["ids"], [b])  # (a, c: as they were given)
    self.assertEqual(self.had(a, b, c), [{"q": 2}, {"q": 1}, {"q": 2}])
    self.assertEqual(self.y.assume(self.name, {"q": 1}, [a])["ids"], [a])  # (named: changed)
    self.assertEqual(self.y.assume(self.name, {"q": 1}, [a])["runs"], 0)
    r = self.y.assume(self.name, {"q": None}, [a, c])
    self.assertEqual((r["runs"], r["now"], r["gone"]), (2, {"not in the study": 2}, {"the study now varies q too": 2}))
    self.assertEqual(self.had(a, b, c), [None, {"q": 1}, None])

  def test_refused(self):
    """Its own value stays as it ran; names, runs and values that are none; nothing changed then."""
    a, b = self.two()
    self.save(q="1, 2")
    new = self.run_("n=1_q=2", queued=5)
    for values, runs, why in (({"q": 1}, [new], "its own q"), ({"q": 1}, [a, new], "its own q"), ({"n": 1}, [a], "its own n"), ({"x": 1}, [a], "x is not one of what varies"),
                              ({"code": "demo"}, [a], "code and variant are known"), ({"q": 1}, [99999], "no run 99999"), ({"q": 1}, [], "no run named"), ({}, [a], "which value")):
      with self.subTest(values=values, runs=runs), self.assertRaisesRegex(ValueError, why):
        self.y.assume(self.name, values, runs)
    with self.assertRaisesRegex(ValueError, "one value, not 1, 2"):
      self.y.assume(self.name, {"q": "1, 2"}, [a])
    self.assertEqual(self.had(a, b, new), [None] * 3)

  def test_not_one_of_its_values(self):
    """Kept, and why it is not in the study; its point as soon as the study has the value."""
    a, _ = self.two()
    self.save(q="1, 2")
    r = self.y.assume(self.name, {"q": "3"}, [a])
    self.assertEqual(r["gone"], {"q = 3 (given) is not one of its values": 1})
    self.save(q="1, 2, 3")
    self.assertEqual(self.now(a), [("n=1_q=3", "yes")])

  def test_a_bad_answer_writes_nothing(self):
    self.two()
    f = self.sb.studies / self.name / "study.toml"
    was = f.read_text()
    with self.assertRaises(FieldError) as e:
      self.save({"q": "1, 2"}, q="1, 2")
    self.assertEqual((e.exception.path, f.read_text()), (["had", "q"], was))
    form = self.y.study_form(self.name)["form"]
    form.update(axes=[*form["axes"], {"name": "q", "values": "1, 2"}], had={"q": "1, 2"})
    self.assertIn("one value, not 1, 2", str(self.y.study_check(self.name, form)))

  def test_renamed_and_removed(self):
    """What they were given follows the name; a value no longer varied: ignored (n alone is their point), back again: as
    given before."""
    a, b = self.two()
    self.save({"q": "1"}, q="1, 2")
    self.save(renamed={"q": "quda"}, q=None, quda="1, 2")
    self.assertEqual((self.had(a, b), self.now(a)), ([{"quda": 1}] * 2, [("n=1_quda=1", "yes")]))
    self.save(quda=None)
    self.assertEqual((self.had(a), self.now(a)), ([{"quda": 1}], [("n=1", "yes")]))
    self.assertEqual(self.y.study_form(self.name)["runs_had"]["given"], {"quda": ["1"]})
    self.save(quda="1, 2")
    self.assertEqual(self.now(a), [("n=1_quda=1", "yes")])

  def test_names_swapped(self):
    a = self.two()[0]
    self.save({"q": "1", "p": "4"}, q="1, 2", p="3, 4")
    self.save(renamed={"q": "p", "p": "q"}, q="3, 4", p="1, 2")
    self.assertEqual((self.had(a), self.now(a)[0][1]), ([{"p": 1, "q": 4}], "yes"))

  def test_as_the_study_has_it(self):
    """2 is 2 and "2" and 2.0 as the study writes it; a text in quotes or not; True is not 1."""
    self.assertEqual([own_value(v, x) for v, x in (([1, 2], "2"), (["2"], 2), ([2.0], 2), (["a b"], "a b"), ([1], 5))], [2, "2", 2.0, "a b", 5])
    self.assertIs(own_value([1, True], True), True)
    a = self.two()[0]
    self.save({"q": "cg"}, q="cg, gmres")
    self.assertEqual((self.had(a), self.now(a)), ([{"q": "cg"}], [("n=1_q=cg", "yes")]))

  def test_a_scaling(self):
    """The resource and the size of a scaling added."""
    a = self.two()[0]
    form = self.y.study_form(self.name)["form"]
    form["scaling"] = {"kind": "strong", "over": "nodes", "counts": "1, 2", "size": "1000"}
    self.y.save_study(self.name, form, had={"nodes": "1", "size": "1000"})
    self.assertEqual(self.had(a), [{"nodes": 1, "size": 1000}])
    self.assertIsNotNone(self.now(a)[0][0])

  def test_a_run_of_several(self):
    """A run of several points: the value added applies to all of them; that of its points is its own."""
    self.study('one_run = ["n"]', script=ONE_RUN.replace("{env}", ""))
    s = self.y.study(self.name)
    slug = self.y.runs_of(s)[0][0]["point"]["slug"]
    a = self.run_(slug)
    self.save({"q": "1"}, q="1, 2")
    e = self.states()[a]
    self.assertEqual((self.had(a), e["current"], [p["key"] is not None for p in e["points"].values()]), ([{"q": 1}], "yes", [True, True]))
    with self.assertRaisesRegex(ValueError, "its own n"):
      self.y.assume(self.name, {"n": 1}, [a])

  def test_put_in_one_run(self):
    """A value added and put in one run (every run goes through its values): a run of before is outdated until it is given
    what it had, then one of the points of such a run: only the others are still to run; accepted it counts for it."""
    a, b = self.two()
    self.study('one_run = ["q"]', axes="n = [1, 2]\nq = [1, 2]", script=ONE_RUN.replace("for n", "for q").replace("--n {n}", "--n {n} # {q}"))
    e = self.states()
    self.assertEqual([(e[i]["run"]["point"]["slug"], e[i]["current"], e[i]["why"][0], e[i]["counts"], e[i]["lacks"]) for i in (a, b)],
                     [(p, "outdated", "the study now varies q too", False, {"q": None}) for p in ("n=1", "n=2")])
    self.assertEqual(self.y.accept(self.name, [a])["runs"], [])
    self.assertEqual(self.y.changes_of(self.name), {"groups": [], "other": 2, "short": 2, "failed": 0})
    self.assertIn("2 runs lack a value", self.sb.cli("study", "accept", self.name, "--run", a, "--run", b).stdout)
    self.assertEqual(self.y.assume(self.name, {"q": 1}, [a])["runs"], 1)
    e = self.states()[a]
    self.assertEqual((e["lacks"], e["short"], [json.loads(x["key"]) for x in e["points"].values()], e["current"]), ({"q": 1}, None, [{"n": 1, "q": 1}], "outdated"))
    self.assertNotIn("the study now varies q too", e["why"])
    self.assertEqual(self.y.accept(self.name, [a])["count"], 1)
    self.assertEqual([x[1] for x in self.new(only=["n=1"])], [["n=1_q=2"]])
    [row] = [r for r in self.y.selection_results(self.name)["rows"]]
    self.assertEqual((row["run"], row["values"], row["current"]), (a, {"n": 1, "q": 1}, "accepted"))
    self.assertEqual([x[1] for x in self.new(ids={a})], [["n=1_q=1"]])
    self.assertEqual(self.y.assume(self.name, {"q": 3}, [a])["now"], {"outdated": 1})
    self.assertIn("q = 3 (given)", self.states()[a]["why"][0])

  def test_status_of_those_not_in_the_study(self):
    """study status: how many, and how many of them are not to count (the counts above it leave those out)."""
    a, b = self.two()
    self.save(q="1, 2")
    said = lambda: self.sb.cli("study", "status", self.name).stdout.splitlines()[-1]  # noqa: E731
    self.assertEqual(said(), "no longer in the study: 2 runs (--all)")
    self.y.x("UPDATE runs SET dont_count=1 WHERE id=?", (a,))
    self.assertEqual(said(), "no longer in the study: 2 runs, 1 of them not to count (--all)")

  def cli(self, *args):
    r = self.sb.cli("study", "assume", self.name, *args, check=False)
    return r.returncode, r.stdout, r.stderr

  def test_cli(self):
    a, b = self.two()
    self.save(q="1, 2")
    code, out, _ = self.cli()
    self.assertEqual(code, 0)
    self.assertRegex(out, rf"(?s)#{a} .*q: not known.*#{b} .*2 runs from before the study varied a value, 2 given none")
    self.assertIn("1 run: q = 2 (now: 1 current)", self.cli("q=2", "--run", str(a))[1])
    self.assertIn("1 run: q = 1 (now: 1 current)", self.cli("q=1")[1])
    self.assertEqual(self.had(a, b), [{"q": 2}, {"q": 1}])
    self.assertIn("q = 2 (given)", self.cli()[1])
    out = self.cli("q=", "--run", str(a))[1]
    self.assertIn("1 run: q not known", out)
    self.assertIn("1 not in the study: the study now varies q too", out)
    code, out, err = self.cli("q=")
    self.assertTrue(code)
    self.assertIn("of which runs?", out + err)
    self.assertEqual(self.had(a, b), [None, {"q": 1}])


class WaitingTest(SubmitCase):
  def test_one_that_waits(self):
    """Queued before the value was added, submitted after: with the study's job script as it is now, so with the value
    it was given; its own values as it was queued."""
    self.y.request = lambda keys, **kw: [self.y.x("INSERT INTO builds (code, machine, variant, state) VALUES (?, ?, ?, 'running')", k)[0] for k in keys]
    self.y.x("DELETE FROM builds")
    self.study(script=JOB)
    ids = self.submit()
    form = self.y.study_form(self.name)["form"]
    form["axes"].append({"name": "q", "values": "7, 8"})
    form["script"] += "\necho q is {q}\n"
    self.y.save_study(self.name, form, had={"q": "8"})
    self.y.x("UPDATE builds SET state='done', env_sh='', fingerprint='host\ta\n', install_sh='x', finished=1")
    self.go()
    self.end()
    self.assertEqual([self.row(i)["error"] for i in ids], [None] * len(ids))
    self.assertEqual(self.state(*ids), ["completed"] * len(ids))
    e = self.y.run_states(self.y.study(self.name))
    for i in ids:
      self.assertIn("q is 8", (Path(self.row(i)["run_dir"]) / "job.sh").read_text())
      self.assertEqual((e[i]["current"], "q" in json.loads(self.row(i)["point"])), ("yes", False))


if __name__ == "__main__":
  unittest.main()
