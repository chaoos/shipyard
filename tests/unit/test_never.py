"""Points never run ([[never]]: studies/never.py, runs/never.py): a rule of the study (a machine, a condition over the
point's values, why) for points a machine will not take. Try and Run (and Run again) leave them out, the counts say them
never run, not to run; the runs there are of them stay, none outdated; how the machine went says nothing of those sbatch
refused there. The shape of the user's study 1: strong scaling over nodes as grids (1x1x1x1 … 2x2x4x4), the zip kind/w in one
run (one_run), jureca's a100 environment refusing 32 nodes and more (QOSMaxNodePerJobLimit: 380, 381, 480, 481); a rule
made from such a run catches its point (both its kinds) only; saved into study.toml as it is (its comments stay), a version
of its own; taken out: its points to run again. The form carries the rules (a page of before: as they were)."""

import json
import tomllib
import unittest

from tests.unit.test_refused import QOS
from tests.unit.test_submitting import SubmitCase

from shipyard.common import FieldError
from shipyard.studies import SUBMIT_FAILED, study_from_form, study_to_form, study_toml

A100, CPU = "local%gpu", "local%default"  # (jureca's a100/… environment, and another of the machine)
STUDY = f"""\
# kronos: strong and weak in one job
name = "{{0}}"
code = "demo"
targets = ["{CPU}", "{A100}"]
script = "job.sh"
one_run = ["kind"]
{{1}}
[scaling]
kind = "strong"
over = "nodes"
counts = ["1x1x1x1", "1x1x1x2", "2x2x2x4", "2x2x4x4"]
size = ["64x64x64x128"]

[zip]
kind = ["strong", "weak"]
w = [0, 1]
{{2}}"""
JOB = "#!/bin/bash\n#SBATCH --nodes={nodes}\n#SBATCH --time=00:05:00\n{env}\n# shipyard: for kind\necho {kind} {w} {run_dir}\n# shipyard: end\n"
P32, P64, P1 = "nodes=2x2x2x4_size=64x64x64x128", "nodes=2x2x4x4_size=64x64x64x128", "nodes=1x1x1x1_size=64x64x64x128"
QOS_RULE = f'\n[[never]]\nmachine = "{A100}"\nwhen = "nodes >= 32"\nwhy = "QOSMaxNodePerJobLimit"\n'


class NeverCase(SubmitCase):
  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    p = cls.sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")

  def kronos(self, head="", tail=""):
    self.name = self.id().rpartition(".")[2]
    self.sb.add_study(self.name, STUDY.format(self.name, head, tail), script=JOB)
    return self.y.study(self.name)

  def run_(self, slug=P1, state="completed", queued=1, target=CPU, **cols):
    """A run of the point slug on target, as it would be submitted now (Sandbox.add_run, of the target named)."""
    from shipyard.runs.helpers import run_fp
    y, s = self.y, self.y.study(self.name)
    r = next(x for x in y.runs_of(s)[0] if x["point"]["slug"] == slug and x["target"] == target)
    m = y.machine(target)
    root = y.root(m, resolve=False) or m.root_expr
    fp = run_fp(y.resolve_run(s, {"id": "new", "target": target, "instance": r["instance"], "rep": 1, "res": {}, "point": r["point"]}, root, None), root)
    p = r["point"]
    row = {"study": s.name, "target": target, "pkey": p["key"], "rep": 1, "slug": slug, "point": json.dumps(p["values"]),
           "points": json.dumps([{"slug": x["slug"], "values": x["values"]} for x in p["subs"]]) if p.get("subs") else None,
           "variant": r["instance"], "state": state, "run_env": json.dumps({"fp": fp}), "finished": 1, "queued": queued, **cols}
    return y.x(f"INSERT INTO runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))[0]

  def plan(self):
    s = self.y.study(self.name)
    return s, self.y.runs_of(s)[0]

  def slots(self, runs):
    """(target, slug) of each run Run would submit."""
    return sorted({(r["target"], r["point"]["slug"]) for r in runs})

  def fill(self, mode="fill", **kw):
    s, runs = self.plan()
    rows, left = self.rows(), []
    new = self.y.new_runs(s, runs, rows, self.y.run_states(s, rows, runs), mode, left=left, **kw)
    return new, sorted(set(left))

  def counts(self):
    s, runs = self.plan()
    return self.y.counts(self.y.plan_rows(s, runs, self.rows(), self.states())[0])


class RuleTest(NeverCase):
  def test_what_it_catches(self):
    """The machine by any part (MACHINE%ENV, the machine, the environment), by id or title, without case; the condition
    over the point's values (nodes: the count, 32 of 2x2x2x4); of a run of several points, each of them."""
    for machine, want in ((A100, {A100}), ("local", {A100, CPU}), ("gpu", {A100}), ("GPU", {A100}), ("", {A100, CPU}), ("default", {CPU})):
      with self.subTest(machine=machine):
        s = self.kronos(tail=f'\n[[never]]\nmachine = "{machine}"\nwhen = "nodes >= 32"\nwhy = "x"\n')
        never = self.y.never_of(s, self.y.runs_of(s)[0])
        self.assertEqual({t for t, _ in never}, want)
        self.assertEqual(len(never), 2 * 2 * len(want))  # (32 and 64 nodes, each of strong and weak)
        self.assertEqual(set(never.values()), {"x"})
    self.sb.set_title("machines", "local", "Jureca")
    try:
      s = self.kronos(tail='\n[[never]]\nmachine = "jureca%gpu"\n')
      self.assertEqual({t for t, _ in self.y.never_of(s, self.y.runs_of(s)[0])}, {A100})
      self.assertEqual(set(self.y.never_of(s, self.y.runs_of(s)[0]).values()), {"never run"})  # (no why)
    finally:
      p = self.sb.cfg_dir / "machines/local.toml"
      p.write_text(p.read_text().replace('title = "Jureca"\n', ""))

  def test_a_machine_not_the_studys(self):
    """A machine it names none of the study's (renamed in the configuration): it catches nothing, a warning; the study loads."""
    s = self.kronos(tail='\n[[never]]\nmachine = "juwels"\nwhen = "nodes >= 32"\n')
    self.assertEqual(self.y.never_of(s, self.y.runs_of(s)[0]), {})
    self.assertEqual(s.never_warnings(), ["never run 1: machine 'juwels' is none of the study's: it catches nothing (renamed?)"])
    self.assertIn(s.never_warnings()[0], self.y.study_plan(self.name)["warnings"])

  def test_wrong(self):
    """A condition that does not read, a name no point has, neither machine nor condition: the study says so."""
    for tail, said in (('when = "nodes >="', "never run 1: when"), ('when = "nodez > 3"', "nodez: no name"), ('why = "x"', "a machine or a condition"),
                       ('machine = 3', r"machine, when, why \(texts\)")):
      with self.subTest(tail=tail), self.assertRaisesRegex(ValueError, said):
        self.kronos(tail=f"\n[[never]]\n{tail}\n")


class LeftOutTest(NeverCase):
  def test_run_and_try(self):
    """Run leaves the points caught out (both kinds of a run: the whole run), says how many; Try too; the others go in."""
    self.kronos(tail=QOS_RULE)
    new, left = self.fill()
    self.assertEqual(self.slots([r for r in new]), sorted({(t, p) for t in (CPU, A100) for p in (P1, P32, P64, "nodes=1x1x1x2_size=64x64x64x128")} - {(A100, P32), (A100, P64)}))
    self.assertEqual(left, [(A100, P32), (A100, P64)])
    new, left = self.fill("try", only=[P32, P1], on=[A100, CPU])
    self.assertEqual(self.slots(new), [(CPU, P1), (CPU, P32), (A100, P1)])
    self.assertEqual(left, [(A100, P32)])
    new, left = self.fill("again", batch={"runs": 2, "warmup": 0})
    self.assertNotIn((A100, P32), self.slots(new))
    r = self.y.submit_study(self.name, "try", only=[P32], on=[A100])
    self.assertEqual((r["runs"], r["never"], r["batch"]), (0, 1, None))
    r = self.y.submit_study(self.name, "fill", on=[A100])
    self.assertEqual((r["runs"], r["never"]), (2, 2))
    self.assertEqual(sorted(x["slug"] for x in self.rows()), sorted([P1, "nodes=1x1x1x2_size=64x64x64x128"]))

  def test_some_points_of_a_run(self):
    """A rule that catches one of a run's points (kind = weak): the run goes in with the others only; the plan says which."""
    self.kronos(tail=f'\n[[never]]\nmachine = "{A100}"\nwhen = "kind == weak and nodes > 16"\n')
    new, left = self.fill()
    self.assertEqual(left, [])
    of = {(r["target"], r["point"]["slug"]): [x["slug"] for x in r["point"]["subs"]] for r in new}
    self.assertEqual(of[(A100, P32)], [P32 + "_kind=strong_w=0"])
    self.assertEqual(len(of[(CPU, P32)]), 2)
    d = self.y.study_plan(self.name)
    self.assertEqual(d["never"], {})
    self.assertEqual(d["never_some"][f"{A100} {P32}"], {P32 + "_kind=weak_w=1": "never run"})

  def test_run_again(self):
    """Run again of a run of a point never run: not either."""
    self.kronos()
    a = self.run_(P32, state=SUBMIT_FAILED, error=QOS, target=A100)
    self.kronos(tail=QOS_RULE)
    new, left = self.fill("again", ids={a})
    self.assertEqual((new, left), ([], [(A100, P32)]))


class KeptTest(NeverCase):
  def kept(self):
    """Runs there are, as the user's: completed ones of both machines, those sbatch refused at 32 nodes, one that failed at 64."""
    self.kronos()
    ids = {"done": self.run_(P1, target=A100), "cpu": self.run_(P32, target=CPU),
           "qos1": self.run_(P32, state=SUBMIT_FAILED, error=QOS, target=A100, job=None, queued=2),
           "qos2": self.run_(P32, state=SUBMIT_FAILED, error=QOS, target=A100, job=None, queued=3),
           "bad": self.run_(P64, state="failed", error="exit 3", target=A100, job="7_0", queued=4)}
    return ids

  def test_counts_and_machine(self):
    """Before: the refused at 32 and 64 failed (and to run), the machine failed. With the rule: both never run (neither to
    run nor failed), how the machine went as its other runs say; the runs stay as they are, none outdated; the plan says them so."""
    ids = self.kept()
    before = self.counts()
    self.assertEqual(before, {"completed": 2, "failed": 2, "new": 6})
    self.assertEqual(self.y.study_plan(self.name)["machines"][A100]["state"], "failed")
    rows, why = self.rows(), {i: e["why"] for i, e in self.states().items()}
    self.kronos(tail=QOS_RULE)
    self.assertEqual(self.counts(), {"completed": 2, "new": 4, "never run": 2})
    self.assertEqual(self.rows(), rows)
    self.assertEqual({i: e["why"] for i, e in self.states().items()}, why)  # (nothing outdated)
    self.assertEqual(why[ids["done"]], [])
    d = self.y.study_plan(self.name)
    self.assertEqual(d["counts"], {"completed": 2, "new": 4, "never run": 2})
    self.assertEqual(d["machines"][A100]["state"], "ok")
    self.assertEqual(d["never"], {f"{A100} {P32}": "QOSMaxNodePerJobLimit", f"{A100} {P64}": "QOSMaxNodePerJobLimit"})
    at = [r for r in d["runs"] if r["target"] == A100 and r["slug"] == P32]
    self.assertEqual(sorted((r["run"] or {}).get("id") or 0 for r in at), [0, ids["qos1"], ids["qos2"]])  # (its runs, and one of its own)
    self.assertTrue(all(r["never"] == "QOSMaxNodePerJobLimit" for r in at))
    self.assertEqual([r["instance"] for r in at if not r["run"]], [None])
    todo = [r for r in d["runs"] if not r["run"] and not r["problem"] and not r.get("never")]
    self.assertEqual(len(todo), 4)  # (Run… 4)
    self.assertGreater(sum(d["node_hours"].values()), 0)
    self.assertAlmostEqual(sum(d["node_hours"].values()), sum(r["node_hours"] for r in todo))  # (the estimate: of those only)
    self.kronos()  # (taken out: to run again, failed again)
    self.assertEqual(self.counts(), before)

  def test_one_that_counts(self):
    """A point never run whose run completed (before the rule): completed, it counts; not never run as well."""
    self.kronos()
    self.run_(P32, target=A100)
    self.kronos(tail=QOS_RULE)
    self.assertEqual(self.counts(), {"completed": 1, "new": 6, "never run": 1})

  def test_done(self):
    """Every point that runs has its runs: the study is done (✓ in the list), the points never run are not missing."""
    self.kronos()
    P2 = P1.replace("1x1x1x1", "1x1x1x2")
    for slug in (P1, P2, P32, P64):
      self.run_(slug, target=CPU)
    for slug in (P1, P2):
      self.run_(slug, target=A100)
    self.assertFalse(self.y.study_summary(self.y.study(self.name))["done"])
    self.kronos(tail=QOS_RULE)
    self.assertEqual(self.y.study_summary(self.y.study(self.name)), {"done": True, "counts": {"completed": 6, "never run": 2}, "node_hours": 0})


class CliTest(unittest.TestCase):
  def test_counts(self):
    """shipyard study: never run after those to run, before those no longer in the study, as the page has them."""
    from shipyard.cli.text import counts_text
    self.assertEqual(counts_text({"gone": 1, "never run": 2, "new": 3, "completed": 4}), "4 completed, 3 to run, 2 never run, 1 no longer in the study")


class MadeFromARunTest(NeverCase):
  def test_from_a_refused_run(self):
    """Never run… of 480 (sbatch refused 32 nodes on jureca's a100): its machine, its point's values (nodes, size: those its
    runs go through; not kind, in one run), sbatch's why; it catches that point (its run of both kinds) only; saved: appended
    to study.toml as it is (its comment stays), a version of its own (never run); widened before (nodes >= 32): 32 and 64."""
    self.kronos()
    a = self.run_(P32, state=SUBMIT_FAILED, error=QOS, target=A100, job=None)
    rule = self.y.never_draft(self.name, run=a)
    self.assertEqual(rule, {"machine": A100, "when": 'nodes == 32 and size == "64x64x64x128"', "why": "QOSMaxNodePerJobLimit"})
    dry = self.y.add_never(self.name, rule, dry=True)
    self.assertEqual((dry["catches"], dry["points"], dry["some"], dry["of"]), (1, [f"{A100} {P32}"], 0, 8))
    self.assertEqual(self.y.never_draft(self.name, target=CPU, point=P1), {"machine": CPU, "when": 'nodes == 1 and size == "64x64x64x128"', "why": ""})
    self.assertEqual(self.y.add_never(self.name, {**rule, "when": "nodez > 1"}, dry=True)["error"][:6], "when =")
    f = self.y.study_entry(self.name)[0]
    was, rows = f.read_text(), self.rows()
    wide = {**rule, "when": "nodes >= 32"}
    self.assertEqual(self.y.add_never(self.name, wide, dry=True)["catches"], 2)
    out = self.y.add_never(self.name, wide)
    self.assertEqual(out["catches"], 2)
    self.assertEqual(out["base"], self.y.study_base(self.name))
    self.assertEqual(f.read_text(), was + QOS_RULE)
    self.assertTrue(f.read_text().startswith("# kronos: strong and weak in one job\n"))
    self.assertEqual(self.y.history_last("studies", self.name)["origin"], "never run")
    self.assertEqual(self.rows(), rows)
    self.assertEqual(self.counts(), {"new": 6, "never run": 2})
    with self.assertRaisesRegex(ValueError, "a machine or a condition"):
      self.y.add_never(self.name, {"why": "x"})
    self.assertEqual(f.read_text(), was + QOS_RULE)

  def test_of_a_point_alone(self):
    """Of a study of its own values: each of them, a number as it is, a text in quotes; the rule reads (it catches that point)."""
    self.study("repeats = 1", axes='n = [1, 2]\nmode = ["a b", "c"]', script="#!/bin/bash\n#SBATCH --nodes=1\n{env}\necho {n} {mode}\n")
    s = self.y.study(self.name)
    slug = next(r["point"]["slug"] for r in self.y.runs_of(s)[0] if r["point"]["values"] == {"n": 2, "mode": "a b"})
    rule = self.y.never_draft(self.name, target="local%default", point=slug)
    self.assertEqual(rule["when"], 'n == 2 and mode == "a b"')
    self.assertEqual(self.y.add_never(self.name, rule, dry=True)["points"], [f"local%default {slug}"])


class FormTest(unittest.TestCase):
  def test_round_trip(self):
    """study.toml → the form → study.toml: the rules as they were; a page of before (no rules in its form): kept; none: gone;
    a row of neither machine nor condition: left out."""
    rules = [{"machine": A100, "when": "nodes >= 32", "why": "QOSMaxNodePerJobLimit"}, {"when": 'kind == "weak"'}]
    data = {"name": "k", "code": "demo", "targets": [A100], "never": rules}
    form = study_to_form(data, __import__("pathlib").Path("/nonexistent"))
    self.assertEqual(form["never"], [dict(rules[0]), {"machine": "", "when": 'kind == "weak"', "why": ""}])
    form["script"] = "#!/bin/bash\n{launcher} {prefix}/bin/demo\n"
    back, _ = study_from_form(form, data)
    self.assertEqual(back["never"], rules)
    self.assertEqual(tomllib.loads(study_toml(back))["never"], rules)
    self.assertIn('\n[[never]]\nmachine = "local%gpu"\nwhen = "nodes >= 32"\nwhy = "QOSMaxNodePerJobLimit"\n', study_toml(back))
    old = {k: v for k, v in form.items() if k != "never"}
    self.assertEqual(study_from_form(old, data)[0]["never"], rules)  # (a page of before)
    self.assertNotIn("never", study_from_form({**form, "never": []}, data)[0])
    self.assertNotIn("never", study_from_form({**form, "never": [{"machine": " ", "when": "", "why": "x"}]}, data)[0])

  def test_field(self):
    """An error of a rule: at its field (tab What runs where)."""
    from shipyard.studies import never_field
    e = never_field(ValueError("k: never run 2: when = 'nodes >=': invalid syntax"))
    self.assertIsInstance(e, FieldError)
    self.assertEqual((e.path, e.step), (["never", 1, "when"], "where"))
    self.assertEqual(never_field(ValueError("k: never run 1: a machine or a condition")).path, ["never", 0, "machine"])
    x = ValueError("k: output file a: when = 'x'")
    self.assertIs(never_field(x), x)


class SavedTest(NeverCase):
  def test_saved_from_the_form(self):
    """Saved from the form: in study.toml, nothing outdated; a wrong condition: at its field, nothing written."""
    self.kronos()
    self.run_(P1, target=A100)
    why = {i: e["why"] for i, e in self.states().items()}
    form = self.y.study_form(self.name)["form"]
    self.y.save_study(self.name, {**form, "never": [{"machine": A100, "when": "nodes >= 32", "why": "QOS"}]})
    s = self.y.study(self.name)
    self.assertEqual([(x["machine"], x["when"].text, x["why"]) for x in s.never], [(A100, "nodes >= 32", "QOS")])
    self.assertEqual({i: e["why"] for i, e in self.states().items()}, why)
    f = self.y.study_entry(self.name)[0]
    was = f.read_text()
    with self.assertRaises(FieldError) as c:
      self.y.save_study(self.name, {**form, "never": [{"machine": A100, "when": "nodes >=", "why": ""}]})
    self.assertEqual(c.exception.path, ["never", 0, "when"])
    self.assertEqual(f.read_text(), was)
    self.assertEqual(json.loads(json.dumps(self.y.study_form(self.name)["form"]["never"])), [{"machine": A100, "when": "nodes >= 32", "why": "QOS"}])


if __name__ == "__main__":
  unittest.main()
