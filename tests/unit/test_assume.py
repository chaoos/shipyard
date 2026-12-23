"""The value existing attempts had of a name the study varies since (runs/assume.py): given as the study is saved, to
attempts chosen later, taken back; never guessed, their own values as they ran, no trace in study.toml.

(Of runs only, no longer here: a run of several points, a value put in one run.)"""

import csv
import json
import unittest
from pathlib import Path

from tests.pointcase import PointCase
from tests.unit.test_collect_submit import CollectCase

from shipyard.common import FieldError
from shipyard.runs.states import own_value

N1, N2 = "step=a_n=1", "step=a_n=2"


class AssumeTest(PointCase):
  def two(self, **kw):
    """The study of before: n = 1, 2, an attempt of each."""
    self.study(**kw)
    return self.att(N1), self.att(N2)

  def save(self, had=None, renamed=None, **axes):
    """The study saved by the form with the values NAME="1, 2" (None: without it)."""
    form = self.y.study_form(self.name)["form"]
    left = [a for a in form["axes"] if a["name"] not in axes]
    form["axes"] = left + [{"name": n, "values": v} for n, v in axes.items() if v is not None]
    return self.y.save_study(self.name, form, had=had, renamed=renamed)

  def had(self, *ids):
    return [json.loads(self.y.one("SELECT assumed FROM attempts WHERE id=?", (i,))["assumed"] or "null") for i in ids]

  def now(self, *ids):
    """What each attempt is now: the data point it is of (its slug), or None, and current."""
    s = self.y.study(self.name)
    slug = {(p["target"], p["key"]): p["slug"] for p in self.y.data_points(s)[0]}
    rs = self.y.repeat_states(s)["attempts"]
    t = {a["id"]: a["target"] for a in self.y.q("SELECT id, target FROM attempts WHERE study=?", (self.name,))}
    return [(slug.get((t[i], rs[i]["key"])), rs[i]["current"]) for i in ids]

  def to_do(self):
    """The data points none of whose repeats is collected."""
    rs = self.y.repeat_states(self.y.study(self.name))
    return sorted(o["point"]["slug"] for o in rs["points"].values() if all(x["state"] == "to do" for x in o["slots"]))

  def rows(self):
    return [dict(r) for r in self.y.q("SELECT id, pkey, slug, point, run_env, variant, state FROM attempts WHERE study=? ORDER BY id", (self.name,))]

  def lacks(self, i):
    return next(r["lacks"] for r in self.y.runs_lacking(self.name) if r["id"] == i)

  def test_given_with_the_save(self):
    """They are runs of the points with it (current: nothing else changed), only the others to run; their own values as
    they ran, nothing of it in study.toml; saved again without an answer: kept."""
    a, b = self.two()
    was = self.rows()
    self.assertEqual(self.save({"q": "1"}, q="1, 2")["assumed"], 2)
    self.assertEqual(self.had(a, b), [{"q": 1}, {"q": 1}])
    self.assertEqual(self.now(a, b), [(N1 + "_q=1", "yes"), (N2 + "_q=1", "yes")])
    self.assertEqual(self.to_do(), [N1 + "_q=2", N2 + "_q=2"])
    self.assertEqual(self.rows(), was)
    text = (self.sb.studies / self.name / "study.toml").read_text()
    self.assertNotIn("had", text)
    self.assertNotIn("assumed", text)
    self.assertEqual(self.save()["assumed"], 0)
    self.assertEqual(self.had(a, b), [{"q": 1}, {"q": 1}])

  def test_results_by_the_point(self):
    """results.csv: the data point's values."""
    a = self.two()[0]
    self.local(a, stdout="t 5\n")
    self.save({"q": "1"}, q="1, 2")
    with open(self.y.study(self.name).results, newline="") as f:
      rows = list(csv.DictReader(f))
    self.assertEqual([(r["n"], r["q"]) for r in rows], [("1", "1"), ("2", "1")])

  def test_never_guessed(self):
    """No answer, or a save by TOML: not in the study, and it says so; what the form asks about."""
    a, b = self.two()
    self.assertEqual(self.y.study_form(self.name)["runs_had"], {"runs": [{"names": ["n", "step"], "more": None, "n": 2}], "given": {}})
    self.assertEqual(self.save({"q": " "}, q="1, 2")["assumed"], 0)
    self.assertEqual((self.had(a, b), self.now(a, b)), ([None, None], [(None, None)] * 2))
    self.assertEqual(self.lacks(a), {"q": None})
    raw = self.y.study_form(self.name)["raw"]
    self.y.save_study_raw(self.name, raw.replace("[axes]", "[axes]\nk = [5]"))
    self.assertEqual((self.had(a), self.lacks(a)), ([None], {"k": None, "q": None}))

  def test_chosen_runs(self):
    """Some had one, others another; those given none yet only, when none are named; taken back: not in the study."""
    a, b = self.two()
    batch = self.collect()
    c = self.att(N1, 2, batch=batch)
    self.save(q="1, 2")
    r = self.y.assume(self.name, {"q": "2"}, [a])
    self.assertEqual(r, {"runs": 1, "ids": [a], "now": {"yes": 1}, "gone": {}})
    self.assertEqual(self.now(a, b, c), [(N1 + "_q=2", "yes"), (None, None), (None, None)])
    self.assertEqual(self.y.assume(self.name, {"q": 2}, batch=batch)["ids"], [c])
    self.assertEqual(self.y.assume(self.name, {"q": 1})["ids"], [b])  # (a, c: as they were given)
    self.assertEqual(self.had(a, b, c), [{"q": 2}, {"q": 1}, {"q": 2}])
    self.assertEqual(self.y.assume(self.name, {"q": 1}, [a])["ids"], [a])  # (named: changed)
    self.assertEqual(self.y.assume(self.name, {"q": 1}, [a])["runs"], 0)
    r = self.y.assume(self.name, {"q": None}, [a, c])
    self.assertEqual((r["runs"], r["now"], r["gone"]), (2, {"not run": 2}, {"no data point of the study has its values": 2}))
    self.assertEqual(self.had(a, b, c), [None, {"q": 1}, None])

  def test_refused(self):
    """Its own value stays as it ran; names, runs and values that are none; nothing changed then."""
    a, b = self.two()
    self.save(q="1, 2")
    new = self.att(N1 + "_q=2")
    for values, runs, why in (({"q": 1}, [new], "its own q"), ({"q": 1}, [a, new], "its own q"), ({"n": 1}, [a], "its own n"), ({"x": 1}, [a], "x is not one of what varies"),
                              ({"code": "demo"}, [a], "code and variant are known"), ({"q": 1}, [99999], "no attempt 99999"), ({"q": 1}, [], "no attempt named"), ({}, [a], "which value")):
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
    self.assertEqual(r["gone"], {"no data point of the study has its values": 1})
    self.save(q="1, 2, 3")
    self.assertEqual(self.now(a), [(N1 + "_q=3", "yes")])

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
    self.assertEqual((self.had(a, b), self.now(a)), ([{"quda": 1}] * 2, [(N1 + "_quda=1", "yes")]))
    self.save(quda=None)
    self.assertEqual((self.had(a), self.now(a)), ([{"quda": 1}], [(N1, "yes")]))
    self.assertEqual(self.y.study_form(self.name)["runs_had"]["given"], {"quda": ["1"]})
    self.save(quda="1, 2")
    self.assertEqual(self.now(a), [(N1 + "_quda=1", "yes")])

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
    self.assertEqual((self.had(a), self.now(a)), ([{"q": "cg"}], [(N1 + "_q=cg", "yes")]))

  def test_a_scaling(self):
    """The resource and the size of a scaling added."""
    a = self.two()[0]
    form = self.y.study_form(self.name)["form"]
    form["scaling"] = {"kind": "strong", "over": "nodes", "counts": "1, 2", "size": "1000"}
    self.y.save_study(self.name, form, had={"nodes": "1", "size": "1000"})
    self.assertEqual(self.had(a), [{"nodes": 1, "size": 1000}])
    self.assertIsNotNone(self.now(a)[0][0])

  def test_status_of_those_not_in_the_study(self):
    """study status: how many, and how many of them are not to count (the counts above it leave those out)."""
    a, b = self.two()
    self.save(q="1, 2")
    said = lambda: self.sb.cli("study", "status", self.name).stdout.splitlines()[-1]  # noqa: E731
    self.assertEqual(said(), "no longer in the study: 2 attempts (--all)")
    self.y.x("UPDATE attempts SET dont_count=1 WHERE id=?", (a,))
    self.assertEqual(said(), "no longer in the study: 2 attempts, 1 of them not to count (--all)")

  def cli(self, *args):
    r = self.sb.cli("study", "assume", self.name, *args, check=False)
    return r.returncode, r.stdout, r.stderr

  def test_cli(self):
    a, b = self.two()
    self.save(q="1, 2")
    code, out, _ = self.cli()
    self.assertEqual(code, 0)
    self.assertRegex(out, rf"(?s)#{a} .*q: not known.*#{b} .*2 attempts from before the study varied a value, 2 given none")
    self.assertIn("1 attempt: q = 2 (now: 1 current)", self.cli("q=2", "--attempt", str(a))[1])
    self.assertIn("1 attempt: q = 1 (now: 1 current)", self.cli("q=1")[1])
    self.assertEqual(self.had(a, b), [{"q": 2}, {"q": 1}])
    self.assertIn("q = 2 (given)", self.cli()[1])
    out = self.cli("q=", "--attempt", str(a))[1]
    self.assertIn("1 attempt: q not known", out)
    self.assertIn("1 not in the study: no data point of the study has its values", out)
    code, out, err = self.cli("q=")
    self.assertTrue(code)
    self.assertIn("of which runs?", out + err)
    self.assertEqual(self.had(a, b), [None, {"q": 1}])


class WaitingTest(CollectCase):
  def test_one_that_waits(self):
    """Collected before the value was added, submitted after (its build done then): with the study's step script as it is
    now, so with the value it was given; its own values as it was collected."""
    self.y.request = lambda keys, **kw: [self.y.x("INSERT INTO builds (code, machine, variant, state) VALUES (?, ?, ?, 'running')", k)[0] for k in keys]
    self.y.x("DELETE FROM builds")
    self.dp()
    self.collect()
    ids = [a["id"] for a in self.attempts()]
    form = self.y.study_form(self.name)["form"]
    form["axes"].append({"name": "q", "values": "7, 8"})
    form["steps"][0]["script"] += "\necho q is {q}\n"
    self.y.save_study(self.name, form, had={"q": "8"})
    self.y.x("UPDATE builds SET state='done', env_sh='', fingerprint='host a\n', install_sh='x', finished=1")
    self.go(2)
    self.done()
    for th in list(self.y._apart.values()):
      th.join(60)
    for t in self.y.poll_jobs(force_study=self.name):
      t.join(60)
    self.y.copy_attempts_left(force_study=self.name)
    for th in list(self.y._apart.values()):
      th.join(60)
    rows = {a["id"]: a for a in self.attempts()}
    self.assertEqual([rows[i]["state"] for i in ids], ["completed"] * len(ids))
    e = self.y.repeat_states(self.y.study(self.name))["attempts"]
    for i in ids:
      self.assertIn("q is 8", (Path(rows[i]["dir"]) / "step.sh").read_text())
      self.assertEqual((e[i]["current"], "q" in json.loads(rows[i]["point"])), ("yes", False))


if __name__ == "__main__":
  unittest.main()
